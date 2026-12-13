# Layali

**Layali** (ليالي, "nights"; Urdu لیالی) is the app's name since 12 Dec 2026, Qasim's choice. It was called
Taraweeh Primer before; the GitHub repository and the folder keep that old name.

Tonight's taraweeh in 2 minutes: a short read, in English, Arabic or Urdu, of what the mosque will recite tonight.
One person per mosque sets the night's ayah range; everyone else opens a share link with no login.
Built for BuildGood 2026 (Quran track), 10 to 13 December 2026.

This page is the whole guide. Work through it from top to bottom, one step at a time.

1. [What is in this folder](#what-is-in-this-folder)
2. [Run it on your Mac](#run-it-on-your-mac)
3. [Put it on Replit](#put-it-on-replit)
4. [After it is live](#after-it-is-live)
5. [Everyday jobs](#everyday-jobs)
6. [Where the words and the fonts come from](#where-the-words-and-the-fonts-come-from)
7. [The rules of the build](#the-rules-of-the-build)
8. [Before you submit](#before-you-submit)

**How this guide was checked.** Every command below was run on 10 Dec 2026 on a
copy of this repository downloaded the way Step 3 describes, with Python 3.11
and Python 3.13, and did what the guide says. That was on a Linux machine, so
two kinds of step could not be run and are marked where they appear:

- the Mac-only steps (opening Terminal, the Python installer, TextEdit, the
  private window);
- every click on Replit. Those are taken from Replit's own documentation as it
  read on 10 Dec 2026. Replit changes its screens often. If a button is not
  where this guide says, stop and ask rather than guess.

A third kind needs the published app and is yours to do: the two tests in
[Check the wrong-PIN lock after publishing](#check-the-wrong-pin-lock-after-publishing).
The Terminal commands of that part were run against a copy of the app on the
same Linux machine.

On 11 Dec 2026, after all 30 nights had been written, the commands of Steps 9,
10 and 12 and of [Everyday jobs](#everyday-jobs) that need no key were run
again on a fresh copy, with Python 3.13, and the parts of this guide that name
nights, counts or costs were brought up to that date.

The same day the published app's start was rehearsed on that Linux machine:
the start command Replit will use, Python 3.11, and a PostgreSQL 16 database
placed a short network hop away (each question to the database took about 12
thousandths of a second to come back, as it does when the database is not on
the same machine). All 60 stored nights loaded. A mosque was created, its lead
signed in and tonight's range was changed. The very first start took about 16
seconds and a later one under 2, and from its first second the app answered
"starting", which is what Replit's check needs (see
[Replit step 6](#replit-step-6-publish)). The tests were also run with
Python 3.11, and once more with every database they use swapped for
PostgreSQL: none failed except those that are about SQLite itself (its files,
or the word "sqlite" in an answer).

**One rule before anything else.** Never paste a key, a PIN or the setup code
into a chat, an email, a screenshot or this repository. They go in the `.env`
file on your Mac and in Replit's Secrets. The setup code and the demo PIN also
go in the submission form for the judges, and nowhere else.


## What is in this folder

| Path | What it is |
| --- | --- |
| `main.py` | Starts the app. This is the file you run |
| `boot.py` | Lets the published app answer "starting" from its first second, while it loads the Quran into its database. You never run it yourself |
| `app/` | The app itself: pages, the night rules, the checks, the page designs |
| `app/pipeline/` | The steps that write a primer, and the checks every primer must pass |
| `app/static/fonts/` | The fonts the pages use, with their licences |
| `data/qul/` | The Quran text and the two translations, exactly as downloaded from QUL |
| `data/primers/` | Primers that are already written, one file for each night and language (`.en.json`, `.ar.json`, `.ur.json`). The app loads them each time it starts |
| `data/sources.json` | The named sources: translations, reciter, the books quoted |
| `data/review.md` | Quotes waiting for your approval, with their IDs |
| `data/approved.txt` | The IDs you have approved |
| `data/hidden.txt` | The IDs of things that must not be shown: a quiz question, a longer summary or one paragraph of it, a night's lesson, a quote "From the scholars", a verse on the du'a list, one sentence of a night's short summary, the short line under a theme, the line under the word of the night. A line there hides one in all three languages, except a line of the last three kinds, which hides the words of one language only, and a line that begins `ar:`, which hides on Arabic pages only; the file's own first lines say how |
| `data/verse_test.md` | The result of the last verse test |
| `data/cost_report.md` | What the model and the Qaf searches really cost while the app was built |
| `scripts/` | Small tools you run by hand (see [Everyday jobs](#everyday-jobs)) |
| `tests/` | The automatic tests. They use no network and cost nothing |
| `.env.example` | A template for your settings file |
| `.replit` | Tells Replit how to run and publish the app |
| `requirements.txt` | The libraries the app needs |
| `requirements-dev.txt` | The same, plus the test tool |
| `docs/submission-checklist.md` | What to check before you press submit |
| `CLAUDE.md` | Notes for Claude Code: the rules it must follow in this repository |


## Run it on your Mac

You need about 15 minutes. Nothing here costs money, and no key is needed to
look around: all 30 nights of the one-juz-a-night plan are already written, in
English, in Arabic and in Urdu, and come with the code.

### Step 1. Open Terminal (Mac step, not run here)

Terminal is the app where you type commands.

1. Press Command and Space together. A search bar appears.
2. Type `Terminal` and press Return.

You should see a window with a line of text ending in `%` and a blinking
cursor. To run a command, type it (or paste it) and press Return.

### Step 2. Check that Python is installed

Python is the language the app is written in. This command asks which version
you have:

```
python3 --version
```

- **You see `Python 3.11` or a higher number** (for example `Python 3.13.17`):
  good. Go to Step 3.
- **A window pops up about "command line developer tools"**: choose Cancel.
  That would install an older Python, which is too old for this app. Install
  Python as described below.
- **You see `command not found`, or a number lower than 3.11**: install Python
  as described below.

To install Python (Mac step, not run here):

1. Open https://www.python.org/downloads/macos/ in your browser.
2. Under "Stable Releases", find the newest line that starts `Python 3.13` and
   has a "macOS installer" link under it. On 10 Dec 2026 that was Python
   3.13.17. Click "macOS installer".
3. Open the downloaded file and click Continue until it says the installation
   was successful.
4. Close the Terminal window, open a new one (Step 1), and run
   `python3 --version` again. It should now say `Python 3.13`.

The app's tests were run with Python 3.11 and 3.13. A newer Python (3.14 or
3.15) will probably work, but it has not been tried.

If `python3 --version` still shows an old number after installing, use
`python3.13` in place of `python3` in Step 5.

### Step 3. Get the code (browser and Mac step, not run here)

1. Sign in to GitHub in your browser and open your `taraweeh-primer`
   repository.
2. Click the **Code** button, then **Download ZIP**.
3. In Finder, open your Downloads folder and double-click
   `taraweeh-primer-main.zip`. A folder named `taraweeh-primer-main` appears.
   (Safari may have unpacked it already; then the folder is simply there.)

The commands in this guide were checked on exactly such a download.

A ZIP is a snapshot. When the code on GitHub changes, download it again; Step 8
says how to keep your settings file.

### Step 4. Go to the folder in Terminal

This command moves Terminal into the folder you just unpacked (`cd` means
"change directory"):

```
cd ~/Downloads/taraweeh-primer-main
```

To check you are in the right place, list the files:

```
ls
```

You should see `CLAUDE.md`, `README.md`, `app`, `boot.py`, `data`, `docs`,
`main.py`, `requirements-dev.txt`, `requirements.txt`, `scripts` and `tests`.

If you see `No such file or directory`, the folder has another name or place.
Type `cd ` (with a space after it), drag the folder from Finder into the
Terminal window, and press Return.

### Step 5. Make a virtual environment

A virtual environment is a private folder, named `.venv`, that holds this app's
libraries so they do not mix with anything else on your Mac. You do this once.

```
python3 -m venv .venv
```

It prints nothing and takes a few seconds. That is correct.

### Step 6. Turn the virtual environment on

```
source .venv/bin/activate
```

The start of the line in Terminal now shows `(.venv)`. You must do this step
again every time you open a new Terminal window, after Step 4.

### Step 7. Install the libraries

This downloads the libraries the app needs (Flask and the others listed in
`requirements-dev.txt`) into `.venv`. It needs the internet and takes under a
minute.

```
pip install -r requirements-dev.txt
```

The last lines should include one starting `Successfully installed`. A notice
that "a new release of pip is available" is harmless.

If you see `command not found: pip`, the virtual environment is not on: do
Step 6 again.

### Step 8. Make your settings file

The app reads its settings from a file named `.env` in this folder. Git ignores
that file, so it never reaches GitHub. This command makes it by copying the
template:

```
cp .env.example .env
```

It prints nothing. Now open the file in TextEdit (Mac step, not run here):

```
open -e .env
```

Each setting is one line: the name, an equals sign, then the value. No spaces
around the equals sign and no quotation marks. Lines starting with `#` are
notes.

**To look around on your Mac you need to fill in one line only: `SETUP_CODE`.**
Type any word you like after `SETUP_CODE=`, save (Command and S) and close
TextEdit. Everything else can wait.

Here is every setting, and where its value comes from:

| Name | What it is for | Where the value comes from |
| --- | --- | --- |
| `QF_CLIENT_ID` | Signs in to the Quran Foundation API (verse audio, the Uthmani script, word data) | Your app in the Quran Foundation Developer Console, https://dev-console.quran.foundation |
| `QF_CLIENT_SECRET` | The secret that goes with the client ID | The same place. It is shown once, when the app is created there |
| `QF_ENV` | Which Quran Foundation service the two values above belong to | Type `production`, or `prelive` if your credentials are the pre-live ones. Pre-live only holds surahs 1 and 2 |
| `QAF_API_KEY` | Searches the classical books on Qaf for the quotes | https://qaf.ai, under Settings, then API |
| `ANTHROPIC_API_KEY` | Pays for the model that writes summaries and translates quotes | The Anthropic API key you made, with a spending cap set on it |
| `PRIMER_ANTHROPIC_API_KEY` | A second name for the same key. When both are filled in, the app uses this one | Leave it empty. It is for a machine where another tool (a coding assistant, for example) sets `ANTHROPIC_API_KEY` for itself: put this app's key here and the app never spends on the other tool's key |
| `LLM_MODEL` | The model's name | Leave it as it is: `claude-sonnet-5-5` |
| `DATABASE_URL` | Where mosques and primers are saved | Leave it empty on your Mac: the app then keeps a file at `instance/primer.db`. On Replit, Replit fills it in. Never add it yourself |
| `SECRET_KEY` | Signs the lead's sign-in so nobody can fake it | A long random string. Replit step 4 shows a command that makes one. Empty is fine on your Mac |
| `BASE_URL` | The app's public address, used in share links and the poster's QR code | On your Mac leave `http://localhost:5000`. On Replit it is the `https://` address of the published app, with no slash at the end |
| `REPORT_EMAIL` | Where "Report a problem" and lost-PIN mail goes | An email address of yours. Visitors can see it, so use one you are happy to publish |
| `SETUP_CODE` | The code someone must type to set up a mosque. While it is empty, nobody can | You make it up. You give it to mosque leads, and it goes in the submission |
| `DEMO_PIN` | The demo mosque's edit PIN. While it is empty, there is no demo mosque | You make it up: 6 to 12 digits. It goes in the submission, so do not reuse a PIN you use elsewhere |
| `START_WORKER` | Whether the app writes new primers in the background | Leave it as `1` |
| `TRUSTED_PROXY_HOPS` | The wrong-PIN lock tells visitors apart by their network address. This says how many of the host's relays (proxies) stand between a visitor and the app | Leave it empty: the app uses 1 at an `https://` address and 0 on your Mac. Change it only if [the lock test](#check-the-wrong-pin-lock-after-publishing) tells you to |

That is every setting the app reads. A test fails if the app starts reading one
that is missing from this table or from `.env.example`.

The four keys (`QF_CLIENT_ID`, `QF_CLIENT_SECRET`, `QAF_API_KEY` and
`ANTHROPIC_API_KEY`) are needed only for writing new primers and fetching
audio. With all of them filled in, setting up a mosque can start the writing of
a new night, which spends Qaf searches and real money (see
[Generate more nights](#generate-more-nights)). To look around for free, leave
them empty.

When you download a newer ZIP later, copy your `.env` from the old folder into
the new one instead of making it again.

### Step 9. Start the app

```
python main.py
```

The first start takes a few seconds, because the app loads the whole Quran from
`data/qul/` into its database. You should see lines like these (each starts
with the date and time, left out here):

```
INFO main: Database: a SQLite file on this machine (...instance/primer.db).
INFO main: QF_CLIENT_ID is not set. It is needed for the Quran Foundation API (audio, Uthmani script, word data).
 * Running on http://127.0.0.1:5000
```

The "is not set" lines list the settings you left empty and what each is for.
They are notes, not errors, and they never show a value. A red line saying
"This is a development server" is also normal on your own computer.

Now open http://localhost:5000 in your browser. You should see the home page,
"Tonight's taraweeh in 2 minutes", with a button "Set up your mosque".

If the folder already holds a database made by an older copy of the code (the
file `instance/primer.db`), start the app in the same way. Each time it starts,
the app adds any column a newer version needs and the older database lacks. On
10 Dec 2026 that is one column: `start_key`, where a lead's own start for a
night is kept. Nothing else in the database is changed, and there is no
command for you to run.

Leave the Terminal window open: the app runs for as long as it stays open.

If something else happens:

- **`Address already in use`, and "Port 5000 is in use by another program"**:
  on a Mac this is usually AirPlay Receiver, which uses the same port (a Mac
  detail, not seen here; the command below was run). Start the app on another
  port instead, and open http://localhost:5001:

  ```
  PORT=5001 python main.py
  ```

- **`No module named flask`**: the virtual environment is not on. Do Step 6,
  then Step 9 again.
- **Your Mac asks whether Python may accept incoming network connections**
  (Mac step, not run here): choose Deny. The app still works on your own Mac.

### Step 10. Set up a test mosque

1. On the home page, click **Set up your mosque**. (If the page says "Setting up
   a mosque is closed", `SETUP_CODE` is empty in `.env`: fill it in as in Step
   8, then stop and start the app as in Step 11.)
2. **Setup code**: type the word you put after `SETUP_CODE=`.
3. **Mosque's name**: anything, for example `Test Masjid`.
4. **Time zone**: start typing your nearest big city and pick it from the list.
5. **How the Quran is divided over the nights**: leave "One juz a night".
6. **First night of taraweeh**: choose **yesterday's date**. This makes
   tonight night 1 or night 2. (Every night's page has the fully vowelled
   script, a play button on each verse and a "Word of the night": they come
   with the written nights in `data/primers/`, so your Mac needs no Quran
   Foundation key to show them.)
7. **Choose an edit PIN**: 6 digits or more.
8. Click **Create the mosque**.

You should see a page titled "Test Masjid is set up" with your PIN, "The link
for everyone" and "The link for you". The PIN is shown this one time only: if
you refresh the page or come back to it, the page says "Your PIN was shown
once" in its place. Open the link for everyone. You should see Night 1 (or
Night 2 if it is past noon): a summary, the themes and verses to listen for.
The last card offers **Test yourself**, a short quiz, and the Summary card
offers **Read the longer summary**, the night in more depth. Nights 1 and 2
have both. A few nights lack one of them:
[The demo mosque](#the-demo-mosque) says which did when this guide was last
brought up to date. Both are described in
[What a reader gets](#what-a-reader-gets).

At the top of the page, the button that reads **العربية** shows the same
night in Arabic, and the globe button beside it opens a small menu of the
three languages: English, العربية and اردو. A browser whose own language is
Arabic or Urdu opens the page in that language first.

"Tonight" changes at noon in the mosque's time zone, not at midnight. If the
page says "Taraweeh has not started at this mosque yet", the first night you
chose is still ahead.

**To see all 30 nights on your Mac**, set up one more test mosque in the same
way and give it a first night 31 days ago or earlier. Its recitation is then
over: its page says "Khatm complete" and lists every night from 30 down to 1,
and each one opens. (The demo mosque is fixed on night 8 and its "Past
nights" lists nights 1 to 7 only. It opens nights 9 to 30 as later nights:
[The demo mosque](#the-demo-mosque) says how.)

A night that has not been written yet says so on the page. Without the keys it
cannot be written on your Mac; that is expected. If you save a range on the
edit page without them, the page says "Saved" and then "This copy of the app
cannot write new primers yet, because its service keys are not set". Nothing
is started, and nothing is counted against the mosque's limit for the day.

### Step 11. Stop the app, and start it again later

To stop: click the Terminal window and press Control and C together.

To start again another day: open Terminal (Step 1), go to the folder (Step 4),
turn the virtual environment on (Step 6), and start the app (Step 9). Steps 5,
7 and 8 are needed only once.

### Step 12. Run the tests

The tests check the night rules, the content checks, quote slicing and every
page. They use no network and no keys, and cost nothing. With the virtual
environment on:

```
python -m pytest -q
```

After two or three minutes of dots you should see a last line that says how
many tests passed and how long they took, with no `failed` and no `error` in
it.
All the tests pass on the code as it is on GitHub. (The count grows as tests
are added, so this guide does not print it. A few may be listed as `skipped`:
those need a PostgreSQL database and are left out on a Mac.) If the line says
`failed`, do not publish: copy the lines above it and ask Claude Code.


## Put it on Replit

Replit will run the app on the internet and give it a public `https://` link.

**Everything in this part is taken from Replit's documentation as it read on
10 Dec 2026. None of it could be tried from where this guide was written.**
The app side of it was tried: the exact start command Replit will use, with
Python 3.11 and a PostgreSQL 16 database (the kind Replit provides), starts the
app, creates its tables and serves every page.

### What you need, and what it costs

- A Replit account with the Core plan active.
- Your `taraweeh-primer` repository on GitHub. It stays private.
- Your keys at hand: the Quran Foundation client ID and secret, the Qaf key and
  the Anthropic key.
- Three things you make up: a setup code, a demo PIN of 6 to 12 digits, and an
  email address for reports.

The app is published as a **Reserved VM**. That is Replit's name for a server
that stays on all the time. The app needs it because it writes new primers in
the background, after the lead has saved a range. Replit's other type,
Autoscale, pauses an app between visits, and Replit's documentation says work
done outside a visit "can stall or stop partway through" there.

Replit's price list on 10 Dec 2026 showed the smallest Reserved VM (0.5 vCPU,
2 GB RAM) at 15 US dollars a month, plus what the live database uses. The
Publishing screen shows the cost before you confirm. Whether to spend it is
your decision; nothing in this guide spends money until Replit step 6.

Do not ask Replit's Agent (its built-in AI) to set up, fix or change this app.
The app needs no changes to run on Replit, and its rules about scripture (see
[The rules of the build](#the-rules-of-the-build)) are not known to that
assistant. If a step fails, copy the error and bring it to Claude Code.

### Replit step 1. Import the repository

1. Open https://replit.com/import
2. Select **GitHub**.
3. Connect your GitHub account when it asks.
4. Choose the `taraweeh-primer` repository.
5. Select **Import**.

You should see Replit's Project Editor open with the project's files.

If the repository list says **No repositories found**: open the **Git
Providers** section of your Replit account settings, disconnect GitHub and
connect it again from that screen, then try the import again.

Your keys are not imported. That is correct: they were never in the
repository.

### Replit step 2. Look at the `.replit` file

`.replit` is the file that tells Replit how to run and publish the app. It came
with the repository. Check that the import left it alone.

1. Open the **Library** sidebar with the button in the upper-right corner.
2. Select the **Files** tab.
3. Open the three-dot menu beside **Search files** and select **Show hidden
   files**.
4. Click `.replit`.

You should see these lines in it. If any is missing or different, stop and ask
Claude Code before going on:

```
run = "PORT=5000 python3 main.py"
deploymentTarget = "vm"
run = ["python3", "-m", "gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--threads", "8", "--timeout", "120", "main:app"]
replitManagedMigrations = false
```

### Replit step 3. Install the libraries

1. Select **+** in the Project Editor's tab bar to open a new tab, type `Shell`
   in **Search tools** and select **Shell**. This is Replit's Terminal.
2. Run this command. It installs the libraries the app needs:

   ```
   pip install -r requirements.txt
   ```

The last lines should include one starting `Successfully installed` (or, if
Replit had already installed them, lines starting `Requirement already
satisfied`).

### Replit step 4. Add the secrets

Secrets is where Replit keeps keys. It does the job of the `.env` file: never
create a `.env` file on Replit.

1. Select **Tools** at the top, find the **Setup** section and select
   **Secrets**.
2. For each row in the table below: select **New Secret**, type the name in
   **Key** exactly as written, paste the value in **Value**, and select **Add
   Secret**.

| Key | Value |
| --- | --- |
| `QF_CLIENT_ID` | Your Quran Foundation client ID |
| `QF_CLIENT_SECRET` | Your Quran Foundation client secret |
| `QF_ENV` | `production` (your pair has been the production one since 12 Dec 2026) |
| `QAF_API_KEY` | Your Qaf API key |
| `ANTHROPIC_API_KEY` | Your Anthropic API key (the one with the spending cap) |
| `SECRET_KEY` | A long random string. See below |
| `BASE_URL` | The public address of the published app. You choose it in Replit step 6; add this secret then |
| `REPORT_EMAIL` | The email address for "Report a problem" |
| `SETUP_CODE` | The setup code you made up |
| `DEMO_PIN` | The demo PIN you made up: 6 to 12 digits. Optional: the demo mosque and the home menu work without it; it only opens the demo's edit page |

What the three Quran Foundation secrets are for on the published app: the
30 written nights do not need them, because their vowelled script, audio
links, word data and surah names come with the files in `data/primers/`. A
night that the app writes itself does: when a lead sets a range of their own,
or picks a plan whose nights are not written yet, the app fetches those
verses from the Quran Foundation as it writes. Without the secrets, or with
`QF_ENV` wrong, such a night is still written, but its verses that no
written night has brought in stay in the simple script with no play button,
and the night may have no "Word of the night".

To make the random string for `SECRET_KEY`, run this in the Shell and copy the
line it prints. It prints 64 random letters and digits, new every time:

```
python3 -c "import secrets; print(secrets.token_hex(32))"
```

Settings not to add:

- **`DATABASE_URL`**. Replit sets it by itself, once for the workspace and once
  for the published app. Adding your own would point the app at the wrong
  database.
- `LLM_MODEL` and `START_WORKER`. Their built-in values are the right ones.
- `PRIMER_ANTHROPIC_API_KEY`. It is only a second name for `ANTHROPIC_API_KEY`
  (see the table in Step 8), and one is enough.
- `TRUSTED_PROXY_HOPS`. Leave it out for now. After publishing,
  [the lock test](#check-the-wrong-pin-lock-after-publishing) tells you
  whether it is needed and what number to give it.

### Replit step 5. Check the database

Replit gives every app a database for building (the development database) and
a separate one for the published app (the production database). This step
makes sure the app is using Replit's database and not a temporary file.

1. Select **Run** at the top of the Project Editor. This runs
   `python3 main.py`, the same command as on your Mac.
2. Look at the **Console**. The first time, the app loads the whole Quran into
   the new database, which can take a minute. After that a start takes a few
   seconds. You should see:

   ```
   INFO main: Database: PostgreSQL, from DATABASE_URL.
   ```

   and no "is not set" line for any secret you added in Replit step 4. (`BASE_URL` is
   not in that list: it is checked after publishing.)
3. The **Preview** shows the home page, "Tonight's taraweeh in 2 minutes", with
   the menu "Try it at the demo mosque" (eight tiles) and "Set up your mosque".

Do this step even if you are in a hurry: Replit's documentation says it creates
the production database when you publish "provided your development database
contains data", and running the app here is what puts data in it.

If something else happens:

- **The Console says `Database: a SQLite file on this machine`**: the
  workspace has no database yet. Open **Tools**, select **Database**, and add
  Replit's database to the project there. Then select Run again and look for
  the PostgreSQL line.
- **A secret is listed as "is not set"**: its name in Secrets has a typing
  mistake. Names are in capitals with underscores, exactly as in the table.
- **`No module named flask`** (or another module): do Replit step 3 again.

**If the published app's Logs say "This is a published app with no
DATABASE_URL"** (you would see this after Replit step 6): the live app has no
database, and every mosque would be lost at the next publish. Open
**Publishing**, select **Adjust settings**, and look under **Production app
secrets** for `DATABASE_URL`. If it is not there, open **Database settings**
in the Publishing pane, turn on **Create production database** if that switch
is shown, and publish again. If it still is not there, stop and ask.

### Replit step 6. Publish

This is the step that starts costing money.

1. Select **Publish** in the upper-right corner. For all the settings, select
   **Tools**, then **Publishing** under **Replit Cloud**.
2. **Domain**: Replit suggests a name ending in `.replit.app`. Change it if you
   like. Write down the full address with `https://` in front, for example
   `https://your-name-here.replit.app`.
3. Go back to **Secrets** (Replit step 4) and add `BASE_URL` with that address as its
   value. No slash at the end.
4. **Who can access your app**: choose **Public**.
5. Select **Adjust settings** and check each of these:
   - **Deployment type**: it should say **Reserved VM**. If it says Autoscale,
     change it to Reserved VM. Replit's documentation says the type cannot be
     changed after publishing without unpublishing first, so check it now.
   - **Machine configuration**: choose the smallest one, 0.5 vCPU and 2 GB
     RAM. The app is small.
   - If it asks for an app type, choose **Web server**.
   - **Run command**, if shown, should be the long line from Replit step 2 written
     with spaces:
     `python3 -m gunicorn --bind 0.0.0.0:5000 --workers 1 --threads 8 --timeout 120 main:app`.
     Leave **Build command** empty.
   - The secrets list (called **Deployment secrets** or **Production app
     secrets**): every name from Replit step 4 should be there, with `BASE_URL`.
     Replit's documentation says in one place that secrets are copied to the
     published app automatically and in another that they are not, so look. Add
     any that is missing.
6. **Database settings**: leave **Set up your production database with your
   current development data** off. The app fills its own database when it
   starts, and test mosques from the workspace do not belong in the live app.
7. Select **Publish**.

Replit now provisions, runs security checks, builds, bundles and promotes the
app. Keep the project open until it finishes. It takes a few minutes.

Replit lets an app go live only if its home page answers within five seconds.
The app is built for that. From its first second it answers every page with
"Layali is starting", and behind that it loads the whole Quran and
the ready-made primers into the new, empty database. In the rehearsal that
first load took about 16 seconds; allow a minute or two on Replit. The page
reloads by itself and turns into the real one when the load is done. Later
starts take a few seconds.

Stop and bring the last twenty lines of the **Logs** in the Publishing pane to
Claude Code (check that no key is in them; the app never prints one) if any of
these happens:

- publishing fails at the last stage (promote);
- a page still says "starting" after five minutes;
- a page says "Layali could not start". Most often that means the
  app cannot reach its database. It tries again every 15 seconds by itself, so
  look once more after a minute before you stop.

### Replit step 7. Open the public link in a private window

This is the test the judges' rules ask for: the link must work for someone who
is not signed in to anything.

1. On your Mac, open a private window (Mac step, not run here): in Safari,
   File, then New Private Window; in Chrome, File, then New Incognito Window.
2. Paste the address from Replit step 6.
3. Do the same on a phone that is not signed in to Replit.

You should see the home page with the menu "Try it at the demo mosque" and
"Set up your mosque". If you see a Replit sign-in page instead, the access setting in
Replit step 6 is not Public.

Then check four more things:

1. Add `/healthz` to the end of the address. You should see
   `{"database":"postgresql","ok":true}`. If it says `"sqlite"` instead, the
   live app is not using Replit's database: go to
   [Replit step 5](#replit-step-5-check-the-database). If it says
   `{"ok": true, "starting": true}`, the app is still loading: look again in a
   minute.
2. In the **Publishing** pane, open the **Logs** and find these lines from the
   app's last start:
   - `Database: PostgreSQL, from DATABASE_URL.` If you see a warning about "no
     DATABASE_URL" instead, go to
     [Replit step 5](#replit-step-5-check-the-database).
   - No warning that "BASE_URL is not its https address". If you see it, fix
     `BASE_URL` in the published app's secrets and select **Republish**.
3. Open the demo mosque (see [After it is live](#after-it-is-live)).
4. Test the wrong-PIN lock: see
   [Check the wrong-PIN lock after publishing](#check-the-wrong-pin-lock-after-publishing).
   It needs a phone and about 20 minutes, and it can wait until the first
   gate below is passed, but do it before you submit.

**Stop here and tell Claude Code that the public link works.** This is the
first gate in the build brief.

### Update the live app later

The live app does not change when the code on GitHub changes. To bring a change
across:

1. In Replit, select **Tools**, then **Git** under **Setup**, and pull the
   latest changes.
2. If `requirements.txt` changed, do Replit step 3 again.
3. Select **Run** and check the Preview still works.
4. Select **Publish**, then **Republish**. The address stays the same.

A changed secret also needs **Republish** before the live app sees it.

Four things to know about a republish:

- Mosques, PINs and primers are safe: they are in the production database.
- A production database made by an older version of the code is brought up to
  date by the app itself when it starts. On 10 Dec 2026 that means one new
  column, `start_key`, where a lead's own start for a night is kept. Nothing
  is removed and there is nothing to run.
- A primer that was being written at that moment is not lost. It goes back in
  the queue by itself after 30 minutes.
- After you submit to BuildGood, do not republish until the winners are
  announced. The rules say nothing in the app or its code may change.


## After it is live

### Set up the first mosque

1. Open the public address and click **Set up your mosque** (or add `/new` to
   the address).
2. Fill in the form as in
   [Step 10 of the Mac part](#step-10-set-up-a-test-mosque), with the real
   setup code, the mosque's real name and time zone, and the real date of its
   first night.
3. Click **Create the mosque**.
4. On the next page, write the PIN down. It is shown this one time only.
   Nobody, including you, can look it up later.
5. "The link for everyone" (it ends in `/tonight`) is the one to share in the
   mosque's group chat. "The link for you" (it ends in `/edit`) is where the
   lead changes tonight's range, with the PIN.

When a lead saves a mosque or a range, the app queues tonight's primer and
tomorrow's if they are not written yet, and writes them in the background.
Each night is written in English, in Arabic and in Urdu: one save queues all
three, and it counts as one run against the limits below. The English is
written first; the Arabic and the Urdu are each translated from it. That uses
the Qaf and Anthropic keys and costs money. Measured over all 30 nights by
11 Dec 2026, one build of a night in English and Urdu came to about 77 US
cents: that is the cost report's average, which counts every stage of a
night at its dearest real run. Nights 9 to 30, the 22 written last, cost
17.19 dollars in all, second tries included, which is about 78 cents a
night. Both figures are in `data/cost_report.md`: the first under "Average
for one build of a night", the second in the note near its top. Where that
file and this line differ, the file is right. Arabic adds about 10 cents a
night: the 30 Arabic nights written on 12 Dec 2026 cost $2.99 in 153 model
calls and sent no Qaf search. So a night written fresh in all three
languages comes to about 90 cents.

A mosque on the "One juz a night" plan whose lead leaves the ranges alone
starts no writing and costs nothing: all 30 of its nights are written and
came with the code. The other two plans have nights of nine quarters, which
are cut differently and are not written, and a lead can move a range to one
nobody has used. For those, a save is the only thing that starts a writing,
and it covers tonight and tomorrow. So at such a mosque a later night is
written only if the lead has pressed a save button on the edit page that
day or the day before.

Three limits in the code keep the cost bounded: 3 such runs per mosque per
day, 40 across the whole app per day, and a stop at 2,000 Qaf searches in a
week. Once 2,000 searches have been sent within seven days, a night that
still needs a search is not written until that count has fallen again; an
Arabic or Urdu translation of a night already written in English needs no
search and is still finished.

If a night could not be written, its page says "Tonight's primer is not ready
yet", and a lead who has entered the PIN also sees a "Try again" button
there. Pressing it has the model asked afresh, because a night that failed
leaves none of the model's replies behind to be served again. It counts as
one more of the day's runs.

On a copy of the app whose Qaf key or Anthropic key is not set, no primer can
be written at all. There a save or "Try again" starts nothing and uses up
none of the day's runs: the lead is told "This copy of the app cannot write
new primers yet, because its service keys are not set", the range itself is
still saved, and readers go on seeing "Tonight's primer is not ready yet".
Once the keys are added (Replit step 4), save once more on the edit page, or
press "Try again" on a night that had failed.

Five wrong PINs within 15 minutes lock the PIN page for that visitor. The
lock ends 15 minutes after the fifth wrong PIN. Until then no PIN is looked
at, not even the right one, and trying again, once or several times at the
same moment, does not make the wait longer. Whether
"that visitor" is counted correctly on Replit is something to test once:
see [Check the wrong-PIN lock after publishing](#check-the-wrong-pin-lock-after-publishing).

### What the lead can change

The lead opens "The link for you" (it ends in `/edit`) and types the PIN. The
top of the page shows tonight as it stands: where it starts, where it ends,
how many ayahs that is and about how many quarters of a hizb.

Under it the lead can set both ends of tonight:

- **From: where tonight starts.** A surah and an ayah, or "Or start at the
  beginning of a juz". Left alone, tonight starts where the plan says: one
  ayah after last night's end.
- **To: where tonight ends.** A surah and an ayah, or "Or choose a length from
  the start": to the end of the quarter, 8 quarters (one juz), or 12 quarters.
  If the lead moves the start and leaves the end alone, the end moves with
  it: tonight then runs for as many quarters from the new start as the plan
  gives that night. To end anywhere else, set the end after moving the start.

As soon as a choice changes, the page shows "If you save this": what tonight
would cover, how that compares with the plan, and what happens to the later
nights. The button **See what changes** does the same, and so does pressing
Return in an ayah box. Read "If you save this" before saving, most of all
after moving the start: it names the ayah tonight would end on. Nothing is
saved until the lead presses **Save tonight's range**.

The rules the page keeps to:

- **How long a night may be.** At most 12 quarters of a hizb from where it
  starts, which is about a juz and a half. Past that the page says "That is
  too far for one night", names the furthest ayah allowed and saves nothing.
  A night cannot end before it starts.
- **What the later nights do.** Tomorrow starts one ayah after tonight's end,
  and each later night keeps the length the plan gives it. So a longer night,
  or a later start, brings the last night forward; a start that goes back
  over verses already recited pushes it later. Verses that a later start
  jumps over are not in tonight or in any later night, and the page says
  which verses those are before the lead saves.
- **Nights already recited never change.**
- **The last night.** The nights stop at the one that ends on the last verse
  of the Quran. From the day after it, the mosque's page says "Khatm
  complete" and the edit page has no range left to set.
- **The tick when a range ends the khatm early.** If the range the lead
  chooses ends on the last verse of the Quran while the plan still had nights
  to go, tonight would become the last night. The page says so and shows a
  box, "Yes, tonight is the last night at this mosque". Without the tick
  nothing is saved, and the page says "Nothing was saved yet."
- **Going back.** When tonight is not on the plan, a button "Go back to the
  plan" puts it back.

A range nobody has used before needs a new primer, which takes a few minutes
to write and counts as one of the mosque's 3 runs for the day (see
[Set up the first mosque](#set-up-the-first-mosque)). The one time this was
tried with the real keys, on 10 Dec 2026 with a range of 50 ayahs, the
English page was ready a little over three minutes after the save and the
Urdu page about four and a half. (That was before Arabic was added. The
Arabic is written after the English, as the Urdu is; a live save has not
been timed with it.) Until then a reader sees "Preparing tonight's primer",
and the page checks again by itself. That run is in
`data/cost_report.md` under its own name.

Two things follow a saved range onto the reader's pages:

- **The line under "Night 8".** It says "Juz 8 of 30" only when the night is
  exactly that juz, from its first verse to its last. For any other range it
  says where the night lies and no more: "In juz 1 of 30", or "In juz 2–3 of
  30" when the range crosses from one juz into the next. The same line is on
  the past-nights list, the large-print sheet and the prep sheet. (On the
  plans "Finish on the 27th" and "Finish on the 29th", every night of nine
  quarters reads "In juz" for the same reason: nine quarters are a juz and
  an eighth.)
- **The picture a chat app shows beside the link.** It is drawn with the
  night's range on it, and its address ends in a mark that changes whenever
  the picture does: a new range, a new name for the mosque. A chat app that
  kept the old picture for the old address is therefore asked for the new
  one. What each chat app does with a link it has already shown could not be
  tried here.

### What a reader gets

"The link for everyone" opens tonight as a few cards to swipe or tap through:
the cover (which night it is, which juz it is or lies in, where the
recitation starts and ends), tonight in brief, the themes, verses to listen
for, one scholar's explanation where the night has one, and a last card with
the share button.

**Added on 12 Dec 2026, at your request:**

- **Recite (Tilawa).** The Listen card has two more ways in: *Recite
  tonight's verses* (choose a stretch, recite from memory with each word
  hidden until it is said, or read along; slips are marked) and *Find a
  verse* (recite a few words heard in the prayer and the page shows the
  verse). Tilawa listens in the phone's own browser; the voice never leaves
  the phone. Its model comes from tilawa.dev the first time (about 25 MB on a
  phone), and it sends tilawa.dev anonymous usage counts, never audio. After
  reciting, a reader can ask for AI-written questions on the verses recited:
  the one place a reader starts a model call, so it has caps of its own.
- **Lanterns.** The last card and the past-nights page show the plan's nights
  as a row of lanterns. Each lights up, on the reader's own phone, when the
  reader reaches that night's last card. Nothing is sent anywhere and there
  is no login; another phone starts dark.
- **Share as a picture.** Under the Share button, a second button sends the
  night as a picture with its link (on a phone, straight into WhatsApp; on a
  computer it saves the picture). The picture shows the mosque, the moon in
  its ring, the night, the juz, the range by surah name and verse number,
  the first sentence of the night's summary (marked "Written with AI") and a
  QR code to the night. It never holds a verse's own text, as you chose.
- **The khatm on a screen.** `/m/<slug>/progress` is a page for a screen in
  the prayer hall: the night, the moon in its ring, how much of the Quran is
  done (with tonight and before it), juz, surahs and verses so far, and when
  the khatm is due. It updates itself every 10 minutes and has a full-screen
  button. The lead's edit page links it ("Show the khatm on a screen"), and
  so does the past-nights page.

**Three languages.** Every page comes in English, Arabic and Urdu. Arabic
is the language beside English, as you decided on 12 Dec 2026: on an
English page the language button at the top reads **العربية**, and on an
Arabic or Urdu page it reads **English**. Beside it, a globe button opens a
small menu that lists English, العربية and اردو, with a tick beside the
page's own. A link with `?lang=ar` (or `en`, `ur`) at the end opens that
language, and the choice is remembered in that browser. Without one, the
page opens in the browser's own language when it is one of the three, and
in English otherwise. Arabic and Urdu pages run right to left.

An Arabic page differs from the other two in two ways, by your choice of 12
Dec 2026 ("The verse alone"):

- **Each verse stands alone** on its paper panel, in the stored Arabic, with
  no translation beside it (`data/sources.json` names none for Arabic). The
  verse shown under a quiz answer stands alone too.
- **Each book quote is shown as the book writes it**: the quoted sentences,
  cut by code from the stored passage, with no translation.

Everything the AI wrote (the summaries, the themes, the notes, the quiz and
the line under the word of the night) is a translation into Arabic of the
English, made by AI, and the lines on the page that name the AI say so. A night that has no Arabic
primer says so and offers the English one, as a night with no Urdu primer
does. The large-print sheet and the imam's prep sheet come in all three
languages too, and each links to the other two. The lead's own pages (the
home page, setting up a mosque, the edit page) stay in English; the home
page repeats its heading in Arabic, and the door poster repeats its title
and its two short lines in Arabic.

Two more parts were added on 10 Dec 2026. A night shows each one only when it
was written for that night, passed its checks, and is not listed in
`data/hidden.txt`. Where a night has no longer summary or no quiz, its button
is simply not there:

- **The longer summary.** On the Summary card, **Read the longer summary**
  opens "Tonight in more depth": the night's verses part by part, in order,
  each part under a heading with the verses it covers. It is a read of a few
  minutes. Closing it and opening it again returns to the same place.
- **The quiz.** On the last card, **Test yourself** opens a few questions on
  the night's verses, one at a time, each with three answers. After a choice
  the page says whether it matched, gives one sentence why, and shows the
  verse the answer comes from, in Arabic with the named translation beside
  it (on an Arabic page, the verse alone). At the end it gives the number
  that matched and one kind sentence. There is no grade.

What is true of both:

- **They are written by AI from the named translation and say so.** The
  English is written from the Saheeh International translation; the Arabic
  and the Urdu are translations of that English, also by AI. Each part
  carries a line saying this, with a link to "How this was made".
- **They are checked twice before a reader sees them, by code and by a
  second AI pass.** The parts of the longer summary must cover the night's
  verses in order with none left out, and may call a verse, a people or a
  religion only what the translation calls it. A second AI pass then reads
  the summary beside its verses and copies out anything it says that they do
  not. A part at fault is written again once and read again. A sentence that
  is still at fault is then taken out by code, together with any later
  sentence that points back at it, and the build's report names each one
  with the reason (it is at the end of `data/review.md`). The whole summary
  is left out when the AI's replies could not be used at all, when a heading
  is still at fault, when a part would be left empty, when more than one
  sentence in five would have to go, or when too little would be left (fewer
  than about 300 words for a night of the usual length). The Urdu is checked
  by code in its turn: a paragraph whose Urdu fails twice is left out of the
  Urdu alone, and the whole Urdu summary is left out when a heading fails, a
  part would be left empty or fewer than two thirds of the paragraphs would
  be left. The Arabic is checked in the same way, and more strictly, because
  Arabic is the Quran's own language: every line the AI writes in Arabic
  must be plain Arabic without vowel marks, and may not repeat four or more
  words in a row of the night's own verses (code compares them letter by
  letter, whatever the spelling). What fails is asked for once more, each
  line is taken from a reply in which it passed, and a paragraph at fault in
  both is left out of the Arabic alone. The Arabic quiz's second AI pass
  reads the verses' own Arabic, which is what an Arabic reader sees beside
  the answer. A quiz question is kept only when a second AI pass, shown the
  question and its verses but not the answer, arrives at the same answer and
  finds the other two answers plainly wrong. That pass is also given the
  whole night, and a question is dropped when one of its wrong answers is
  something the night itself says or could fairly be defended. Neither part
  may repeat the stored
  translation word for word: the words are the AI's own, and a quotation is
  something only code copies. Code also refuses, by word lists of its own, a
  question about a ruling, a question that names another faith's people, one
  that rests on a word the translator added in brackets, and a wrong answer
  that would put harm or fault beside Allah, a prophet or anyone revered.
  The lists are blunt on purpose: they refuse some sound questions sooner
  than let one such through. The verse shown with an answer is copied by
  code from the stored Quran and the published translation; the AI does not
  write it.
- **A person can still take one away.** A quiz question, one paragraph of a
  longer summary or a night's whole longer summary whose ID is on a line of
  `data/hidden.txt` is not shown, in any of the three languages. A line that
  begins `ar:` (for example `ar:quiz-...`) hides it on Arabic pages only,
  for a fault in the Arabic wording alone. Nothing is deleted:
  take the line out and it shows again the next time the app starts. When
  hiding leaves a night with fewer than three questions, that night has no
  quiz. Every paragraph has an ID built from its English words
  (`para-<surah>-<ayah>-<8 characters>`), the same in all three languages. A
  part with no paragraph left is not shown, and a summary left with fewer
  than three parts or fewer than two thirds of its paragraphs is not offered
  at all. A paragraph that is written again gets a new ID, so its old line
  no longer hides it.
- **Quiz answers never leave the phone.** The page sends nothing when a
  reader answers. The answers are kept in that browser tab only, so the quiz
  can be reopened where it was left, and they are gone when the tab is
  closed.
- **They work without JavaScript.** The longer summary is then part of the
  page, and each quiz question has a "Show the answer" line to open.

A person still has to read the questions: see the last part of
[Check the shipped primers](#check-the-shipped-primers).

Three of the older parts can be taken away in the same way, with a line in
`data/hidden.txt`: a night's lesson (the scholar's explanation), one quote
"From the scholars" under a theme, and one verse on the list of du'as. A night
whose lesson is hidden has no lesson card, like a night for which none could
be made. A theme whose quote is hidden shows the quotes it has left. A verse
taken off the du'a list stays everywhere else it is shown; only the list and
its count change, and a night with no verse left on the list has no du'a
list. A line there also keeps an occasion report or a dictionary entry hidden
even when its ID is in `data/approved.txt`: hidden wins.

Since 11 Dec 2026 two parts of the overview can be taken away as well: one
sentence of the short summary (the card "Tonight in brief"), and the short
line under a theme on the themes card. These two work differently from all
the others: **a line hides the words of one language only.** Nothing is
stored that ties an English sentence to its Arabic or Urdu translation, so
code builds each ID from the words themselves, and the English, the Arabic
and the Urdu wording each have their own ID. To hide a thing in every
language, list each language's ID.

- A sentence of the short summary has an ID that starts `brief-`, then the
  night's first and last verse, then 8 characters, for example
  `brief-23-1-25-20-1c4cfc7f`. The sentences left in its paragraph close up
  and read on. A paragraph with no sentence left is not shown.
- A theme's short line has an ID that starts `gist-`, then the theme's own
  first and last verse, then 8 characters. A theme whose line is hidden keeps
  its title, its verses and its quotes.
- The one line under the word of the night, saying why the word matters
  tonight, has an ID that starts `why-`, then the word's verse and its place
  in the verse, then 8 characters, for example `why-39-53-8-0f19a5ee`. A night
  whose line is hidden still shows the word, its sound, its meaning and its
  verse; only the line goes.
- There is no lower limit here. If every sentence of a night's short summary
  is hidden in one language, that night has no Summary card in that language,
  and the button **Read the longer summary** goes with the card.
- Before hiding a sentence, read the one after it. If it opens with "They",
  "This", "But" or the like, it leans on the one being hidden.
- Never type one of these IDs by hand: copy it from the list that
  `python scripts/check_bundles.py --parts` prints. A sentence or a line that
  is written again gets a new ID, so its old line no longer hides it.

On the du'a list, verses that follow one another in the same surah are one
du'a: they are shown together on one panel, each verse with its own
translation (and its own Play button where the verse has audio), under one
heading that gives the span, for example "20:25 to 20:35". A line such as
"3 du'as in tonight's recitation" counts those entries, not the verses, and
so does the limit of seven on a reader's page. The prep sheet lists them all.

### The demo mosque

The demo mosque is for the judges. The app creates it by itself at start-up
when `DEMO_PIN` is set, and corrects it on every start, so there is nothing to
click.

- Its page: the public address followed by `/m/demo/tonight`
- Its edit page: the public address followed by `/m/demo/edit`, opened with
  the PIN you put in `DEMO_PIN`
- It is always on night 8, whatever the date. On its edit page a change is
  shown but never saved, and it never starts the writing of a primer.

To change the demo PIN, change `DEMO_PIN` in the published app's secrets and
select **Republish**. If the PIN is not 6 to 12 digits, the Logs say
"DEMO_PIN cannot be used" and no demo mosque is made.

On 11 Dec 2026 all 30 nights of the one-juz-a-night plan are written, in
English and in Urdu. The demo's tonight page opens on night 8 and "Past
nights" lists nights 1 to 7. Nights 9 to 30 open at the demo too, in two
ways:

- from the demo's edit page: the list **Preview a night** there links every
  night from 1 to 30;
- by the address: the public address followed by `/m/demo/night/12` opens
  night 12, and so on for any night up to 30.

No reader's page of the demo links to a night after night 8, so a judge who
does not open the edit page or type the address sees nights 1 to 8. A night
after tonight says what it is: the pill on its cover reads "A later night",
the line under its range reads "Range from the mosque's plan: one juz a
night", and its last card says, for example, "Night 12 is still to come".
Only the demo opens such a night, because its night is fixed. At any other
mosque a night that has not been reached answers "That night is not open
yet". To see all 30 nights listed as past nights, set up a test mosque as in
[Step 10 of the Mac part](#step-10-set-up-a-test-mosque).

Every night was written under the rules described in
[What a reader gets](#what-a-reader-gets): the older parts of nights 9 to 30
late on 10 Dec 2026, their quiz and their longer summaries in the first
hours of 11 Dec (by the UTC clock). The nights were then read beside the
stored translation by AI agents. You have not read them yet. What those
readings would not show is listed in `data/hidden.txt`, each line with its
reason, for you to decide. As the primers and that file stood on 11 Dec
2026:

| Night | Longer summary | Quiz |
| --- | --- | --- |
| 7, 12, 14, 24 | written, English and Urdu | not shown: fewer than three questions are left once the hidden ones are taken out |
| 30 | English only: the Urdu did not pass the code's checks | shown |
| every other night, with night 8, the demo's tonight | written, English and Urdu | shown |

So on the demo's tonight page a judge finds both the quiz and the longer
summary.

Five more things were true on that date:

- `data/hidden.txt` hid 19 quiz questions; that is what leaves the four
  nights in the table's first row without a quiz.
- "Written" is not yet "shown whole". 28 paragraphs of the longer summaries
  were hidden: 11 on nights 1 to 6, and 17 on nights 9, 10, 11, 13, 14, 18,
  19, 20, 27, 28 and 30. No night lost its longer summary to those lines.
- Five lines hid words of the overview, each in one language: one sentence
  of night 18's short summary in English and the same sentence in Urdu, the
  Urdu short line of theme 2 on night 21, and the short line of theme 4 on
  night 30 in English and in Urdu. The last two are there for the rule only
  (the reason is above their lines in the file).
- The Urdu longer summary of nights 18 and 29 has one paragraph fewer than
  the English, taken out by code when it was built.
- Nights 19, 23 and 24 have no lesson card, because their lesson is hidden.
  Nights 10, 14, 21, 22 and 25 have no du'a list: night 10's one verse is
  hidden, and the other four never had one.

This goes out of date whenever a night is built again or a line of
`data/hidden.txt` changes. `python scripts/check_bundles.py` prints the
picture as it is today (the lines under "Kept from readers by
data/hidden.txt" and the summary at the end), and with `--parts` it lists
every summary, paragraph and question night by night. Trust it over this
table. The same command names any night that has no primer, under "Nights of
the one-juz preset with no bundle yet"; on 11 Dec 2026 it said "none: all
are made" for both languages, and on 12 Dec 2026, once the Arabic nights
were written, it said so for all three.

Since 12 Dec 2026 all 30 nights, the demo's tonight among them, show their
verses in the fully vowelled (Uthmani) script, with a play button on each
verse, the surahs' names, and a "Word of the night". Until then only nights 1
and 2, and night 3's verses from surah 2, had them, because the Quran
Foundation credentials were the pre-live ones, which cover surahs 1 and 2
only. With the production credentials the stored Quran was filled for every
night, and `scripts/add_word.py` added the word of the night to nights 4 to
30 and changed nothing else in them (see
[Add a missing word of the night](#add-a-missing-word-of-the-night)). All of
it travels in the files in `data/primers/`, so the published app shows it
from its first start, with or without a working Quran Foundation key. What
is new on those nights and has not been read by you: each word's one line
saying why it matters tonight (written by AI), and each word's dictionary
quote, which stays hidden until you approve it
([Approve quotes](#approve-quotes)). Two AI readers read the new lines on 12
Dec 2026: 26 of the 60 lines (12 English, 14 Urdu) are hidden in
`data/hidden.txt` with the reason beside each, and 8 dictionary quotes whose
translation they found at fault stay hidden even if approved.

Later on 12 Dec 2026 all 30 nights were written in Arabic as well, each
translated by AI from the stored English night (see
[Generate more nights](#generate-more-nights)), so the demo's tonight and
every other night open in Arabic. AI readers read the Arabic that day, beside
the verses; you have not. As the Arabic nights were written, before those
readers' lines were added to `data/hidden.txt`:

- Nights 6, 11, 27 and 28 have no longer summary in Arabic. In both of its
  replies the AI's Arabic repeated four or more words of the night's verses
  in too many places, and code left the summary out. The English and the
  Urdu have theirs.
- Night 7 has no quiz in Arabic: only two of its questions passed the
  Arabic checks, and a quiz needs three. (Its English and Urdu quiz is not
  shown either, for the reason in the table above.)
- On nights 5, 7, 15, 16, 22, 24, 26 and 30 the Arabic longer summary has
  fewer paragraphs than the English (four fewer on night 7, three on night
  26, two on night 30, one on each of the others), taken out by code.
- The lines already in `data/hidden.txt` hide in Arabic too. So nights 12,
  14 and 24 have no Arabic quiz, as in English and Urdu, and night 28 has
  none in Arabic only: its Arabic quiz has one question fewer than the
  English, and the two lines that leave the English three questions leave
  the Arabic two.

What the AI readers would not show in Arabic is in `data/hidden.txt`, each
line with its reason: 73 lines, added on 12 Dec 2026 after six AI readers
read the Arabic, two per night. 26 of them hide Arabic that echoes the
night's own verses: four words in a row once a joined wa or fa is set
aside, or the same four words in another order, which the build's own
check (exact runs only) let through. Three of the 73 also hide the English
or the Urdu, because the same fault is there: the night 20 paragraph that
puts Abraham's people among those punished, and the English and Urdu gists
of night 7's theme 4. With these lines, the Arabic longer summary of nights
3, 10 and 18 keeps too little to be offered, and nights 2, 6, 10 and 11
lose their Arabic quiz as well. A line that hides the Arabic
alone begins `ar:`, or is the `brief-`, `gist-` or `why-` ID of the Arabic
wording. `python scripts/check_bundles.py` prints what each language shows
today.

### Check the wrong-PIN lock after publishing

Five wrong PINs lock the PIN page for 15 minutes. The lock is meant to stop
one visitor, and the app tells visitors apart by their network address. A
published app never sees that address directly: Replit's own relays (called
proxies) pass each visit on, and each one adds the address it saw to a list.
The setting `TRUSTED_PROXY_HOPS` tells the app how many of those relays there
are. Left empty, the app uses 1 at an `https://` address.

Nobody can look that number up from outside Replit, so test it once, on the
published app. Do it well before the judges look: the test locks the demo's
PIN page for 15 minutes for the phone you use, and for everyone if the number
turns out to be wrong.

**Test 1: one person's wrong PINs must not lock anyone else.** You need a phone
with mobile data, and your Mac on Wi-Fi.

1. On the phone, turn Wi-Fi off, so that it uses mobile data. The phone and the
   Mac are now on two different networks.
2. On the phone, open the public address followed by `/m/demo/pin`.
3. Type a wrong PIN (`000000`, unless that is your demo PIN) and press **Open
   the edit page**. Do this six times. The first tries say "That PIN is not
   right". From the fifth try on the page says "5 wrong PINs in a row. For
   safety, wait 15 minutes and try again." The phone is now locked, which is
   correct.
4. Straight away, on the Mac, open the same `/m/demo/pin` address and type the
   **right** demo PIN.
   - **The edit page opens**: good. The lock stopped the phone only.
   - **The Mac also says "wait 15 minutes"**: first check that the phone's
     Wi-Fi really was off. If it was, the number is wrong: the app is counting
     every visitor as one, so anyone's five wrong PINs lock everyone out,
     judges included. Read the hint in the Logs (next paragraph) for the
     number to use; if there is no hint, use `2`. Add the secret
     `TRUSTED_PROXY_HOPS` with that number to the published app (Replit step
     4), select **Republish**, wait 15 minutes for the lock to clear, and do
     this test again.

**A hint in the Logs.** Before you go on to Test 2, open the **Logs** in
Replit's Publishing pane and look for a line starting `Wrong-PIN lock: a
request to the PIN page came with`. It gives the number of addresses that
arrived with a visit to the PIN page, and when the visit came from an ordinary
phone that is the number `TRUSTED_PROXY_HOPS` should be. The line never
contains an address. No such line means the two numbers already agree. It is a
hint only; the two tests are what decide. (Test 2 sends one made-up address
extra on purpose, so it adds a line with a number one higher. Ignore that
one.) A second line, written each time the app starts, says which number is
in use: `Wrong-PIN lock: trusting 1 proxy in front of the app`.

**Test 2: the lock must not be dodged.** Do this one after Test 1 has passed.
It is run in Terminal on your Mac, from any folder. Paste the first line with
your own public address in it, then paste the rest as one block:

```
SITE=https://your-name-here.replit.app
```

```
TOKEN=$(curl -s -c pin-test.txt "$SITE/m/demo/pin" | sed -n 's/.*name="csrf_token" value="\([^"]*\)".*/\1/p')
for n in 1 2 3 4 5 6; do
  curl -s -o /dev/null -w "%{http_code}\n" -b pin-test.txt -H "X-Forwarded-For: 203.0.113.$n" -d "csrf_token=$TOKEN" -d "pin=000000" "$SITE/m/demo/pin"
done
rm pin-test.txt
```

It sends six wrong PINs (`000000` again; change it in the block if that is your
demo PIN), each one claiming to come from a different, made-up address, and
prints one number for each answer. 403 means "wrong PIN", 429 means "locked".

- **`403` four times, then `429` twice**: good. The app ignored the made-up
  addresses and counted all six against your Mac.
- **`403` six times**: the number is too high. The app believed the made-up
  addresses, so someone could guess PINs without ever being locked. Lower
  `TRUSTED_PROXY_HOPS` by one (if you never added it, add it with the value
  `0`), select **Republish**, and do both tests again.
- **Anything else** (for example `400` or `404` six times): the test did not
  reach the PIN page. Check the address in the first line: `https://` at the
  start, no slash at the end.

When both tests pass, the number is right. Your Mac's network stays locked out
of the demo's PIN page for 15 minutes after Test 2; then it clears by itself.
If no number makes both tests pass, stop and bring both results to Claude
Code.

The Terminal block was run on 10 Dec 2026 against a copy of the app on the
machine this guide was written on, once with the number right and once with it
too high, and printed what is described above. Neither test could be tried on
Replit itself: that part is yours.

### What goes in the submission

The public address, the demo mosque's address, `DEMO_PIN` and `SETUP_CODE`.
The full list is in
[docs/submission-checklist.md](docs/submission-checklist.md).


## Everyday jobs

Each of these is run from the project folder with the virtual environment on
(Steps 4 and 6 of the Mac part), or by asking Claude Code to run it.

A change made on your Mac reaches the live app only after it is on GitHub and
you have done [Update the live app later](#update-the-live-app-later). The
simplest ways to get a change onto GitHub are to ask Claude Code to make it, or,
for a small text file such as `data/approved.txt`, to open the file on
github.com, click the pencil icon, edit, and commit the change there.

### Approve quotes

Two kinds of quote are saved hidden and stay hidden until you approve them one
by one: "Why it was revealed" reports and the dictionary entry under "Word of
the night".

1. Open `data/review.md`. Each item shows its ID, the book and page, a link to
   the passage on Qaf, a link to the printed page, the Arabic (copied by code
   from Qaf) and the app's English and Urdu translations (made by AI).
2. Check the Arabic against the linked source, and read both translations.
3. To approve an item, copy its ID (for example an ID that starts `word-` or
   `occasion-`) onto a line of its own in `data/approved.txt`. To reject it, do
   nothing: it stays hidden.
4. The app reads `data/approved.txt` when it starts. On your Mac, stop and
   start it (Step 11). For the live app, republish.

`data/review.md` gives no Arabic translation, because an Arabic page needs
none: there an approved quote is shown as the book writes it. One ID
approves the quote in all three languages.

After the restart, an approved dictionary entry appears on that night's page
under "Word of the night", headed "One sense of this word, from" and the
book's name. An approved "Why it was revealed" report shows only at a mosque
whose lead has also switched on "Show 'Why it was revealed'" on the edit page.

Do not edit `data/review.md` by hand. `scripts/generate.py` rewrites it
whenever a run builds something.

### Generate more nights

`scripts/generate.py` writes the primers for the one-juz-a-night plan and
saves them in `data/primers/`, so that the app can show them without writing
them again. All 30 nights are there: in English and in Urdu since 11 Dec
2026, and in Arabic since 12 Dec 2026. `python scripts/check_bundles.py`
says which are there today. So there is
nothing left to generate. This part is for the day a night has to be written
again, for example after a source is changed
([Change a named source](#change-a-named-source)). Read
"Before you build a night again" at the end of this part first.

Always look at the plan first. This prints what would be built and the
projected cost. It spends nothing, writes nothing and needs no key:

```
python scripts/generate.py --nights 9-11 --dry-run
```

With every night written, you should see this, with an amount wherever
`$...` stands here:

```
Nights: 9, 10, 11   Languages: en, ur, ar
To build: 0 primer(s); 9 already ready.
Projected model cost: about $0.00, the figure checked against the $20 limit
  (per night: ar $..., en $..., ur $...; a cautious estimate: this database holds no earlier run).
Qaf searches: at most 0 (12 a night); answers already cached cost none.
Nothing to build.
```

The script learns which nights are ready from the app's database, not from
the files in `data/primers/`. If the app has never been started in this
folder, a first line says "Dry run: there is no database with primers yet, so
every night counts as not built", and the plan lists all nine as still to
build. Start the app once (Step 9), stop it (Step 11) and run the dry run
again. A run without `--dry-run` does not make that mistake: its first step
is to load the nights that came with the code into the database, as the app
does when it starts, so it says "Nothing to build" for them and writes
nothing again. Only `--force` writes a ready night again.

To see what writing nights again would cost, add `--force`, which counts a
ready night as one to build:

```
python scripts/generate.py --nights 9-11 --force --dry-run
```

You should see something like this. (The amounts change each time the cost
report is brought up to date, so this guide does not repeat them.)

```
Nights: 9, 10, 11   Languages: en, ur, ar
To build: 9 primer(s); 0 already ready.
Projected model cost: about $..., the figure checked against the $20 limit
  (per night: ar $..., en $..., ur $...; a cautious estimate: this database holds no earlier run).
At the measured average: not known (data/cost_report.md gives no average for every language asked for).
Qaf searches: at most 36 (12 a night); answers already cached cost none.
Dry run: nothing was built and nothing was written.
```

There are two cost figures. The first is the one the script checks against
its 20-dollar limit. "A cautious estimate" means the script used its built-in
guess, which is on the high side, because the database on your Mac has no
record of an earlier run. The second is what the same nights would cost at
the average really measured so far, read from `data/cost_report.md`. Expect
the bill to be nearer the second figure, and plan for the first. While that
file has no Arabic average (the Arabic nights of 12 Dec 2026 are not in it),
the second figure says "not known" whenever Arabic is in the plan; add
`--languages en,ur` to see it for those two.

If the cost is one you accept, run the same command without `--dry-run`. This
spends real money and real Qaf searches, and it needs all four keys in `.env`:

```
python scripts/generate.py --nights 9-11 --force
```

A night gets the Uthmani script, the audio and the "Word of the night" only
where the Quran Foundation credentials reach its surahs. Production
credentials (the app's since 12 Dec 2026, with `QF_ENV` set to `production`)
reach all 114. With pre-live ones, a night past surah 2 is still written,
but without those three.

It works in batches of five nights. After each batch it prints a flag report:
failed checks, dropped items, term-filter hits and items waiting for your
approval. At the end it rewrites `data/review.md`.

Each primer has two optional parts, the longer summary and the quiz. A night
whose summary or quiz could not be made is still ready and still shown; the
flag report says which part is missing, and that night's page simply has no
button for it.

If a night fails, the script goes on to the next one and lists the failed
nights at the end, under `Failed:`. Run the command again, this time without
`--force`: nights that are ready are skipped, so only the failed ones are
built. This works because
a night that failed leaves none of the model's replies in the saved answers
(`data/cache/`), so the model is asked afresh instead of being handed the
reply that failed. The Qaf answers stay saved, so a search that was already
answered is not sent again, and a second try costs at most about what one new
night costs. If the same night fails several times, copy its `Failed:` line
and ask Claude Code.

The options, read from the script itself:

| Option | What it does |
| --- | --- |
| `--nights 1,2` or `--nights 1-5` or `--nights all` | Which nights. Without it: nights 1 and 2 |
| `--languages en` | Which languages, English first. Without it: `en,ur,ar`. `--languages ar` alone writes only the Arabic, from the English nights already stored |
| `--dry-run` | Show the plan and the projected cost, then stop |
| `--force` | Build a night again even when it is already ready |
| `--query-style verse` or `verse+surah` | How the lesson search is worded. Without it: as `data/sources.json` says |
| `--qasim-approved-cost` | Allow a run projected to cost over 20 US dollars. Without it the script refuses such a run |
| `--saved-searches` | Send no Qaf search at all: use only the Qaf answers already saved in `data/cache/`. Needs no Qaf key |
| `--bundles-dir DIR` | Write the primers, and a review list made from them, into the folder `DIR` instead of `data/primers/` and `data/review.md`: for a trial whose nights must not ship |

`--saved-searches` is for building nights again after a change that needs no
new search, as when the longer summary and the quiz were added to nights 1 to
8. The model is still asked for whatever is not saved, so it costs model
money but no searches. A search that is not saved counts as failed, and the
part of the primer that needed it is left out. The folder `data/cache/` is
not in the repository, so on a fresh download there are no saved answers and
this option is of no use there.

For scale: writing nights 9 to 30 on 10 and 11 Dec 2026 took 197 Qaf searches
and 17.19 dollars for the 22 nights in English and Urdu, second tries
included (`data/cost_report.md`). Writing all 30 nights in Arabic on 12 Dec
2026 took 153 model calls, $2.99 and no Qaf search. All 30 nights at once
are projected over the 20-dollar limit, so `--nights all --force` is refused
unless `--qasim-approved-cost` is added. The script stops by itself if the
Qaf searches of the last seven days reach 2,000; run the same command again
a few days later.

**The Arabic nights.** An Arabic night is a translation, by AI, of the
English night already stored: the short summary, the themes and the notes,
the longer summary, the quiz and the line under the word of the night. The
book quotes are not translated, because an Arabic page shows them as the
books write them, so no Qaf search is sent. The 30 Arabic nights were
written with this command:

```
python scripts/generate.py --nights all --languages ar --saved-searches
```

`--languages ar` never writes the English or the Urdu again, and it needs
the English night to be ready. The dry run counts 18 cents a night for
Arabic, Urdu's cautious figure; the real run came to about 10. Before an
Arabic night is saved, code holds what the AI wrote to rules of its own:
plain Arabic without vowel marks (a single marked word loses its marks; two
marked words side by side are refused), no Latin letters, the honorific
after a prophet's name written out in words, and never four or more words
in a row of the night's own verses, compared letter by letter whatever the
spelling. What fails is asked for once more. A paragraph of the longer
summary or a quiz question still at fault is left out, and a longer summary
or a quiz left too short is left out whole, in Arabic only. A line of the
short summary, the themes or the notes still at fault stops the Arabic night
from being saved at all. `python scripts/check_bundles.py` checks the
four-word rule again on every Arabic file.

Afterwards, the new files in `data/primers/` and the new `data/review.md` need
to be committed and pushed to GitHub, then brought to the live app.

**Before you build a night again.** Three things follow from it, whatever the
reason:

- What the AI writes for that night is new, so everything that was read on
  it has to be read again before it counts as read.
- The IDs of its quiz questions and of the paragraphs of its longer summary
  are built from their words. New words have new IDs, so the lines in
  `data/hidden.txt` for that night stop matching and hide nothing.
  `python scripts/check_bundles.py` lists every line that matches nothing.
- A night that is built again on a machine without the saved answers
  (`data/cache/`, which is not in the repository) is paid for in full, Qaf
  searches included.

And one more for nights 3 to 30. They were first written while the stored
Quran had only the simple script for them; it now holds the Uthmani script.
The requests for a night's lesson and its "Why it was revealed" reports
carry the verse as the page shows it, so with `--force` those two are asked
for afresh even on the machine that holds the saved answers. So is every
Urdu line of the night, because the Urdu is asked for as one list and the
list now holds one more line, the word of the night's. What comes back is
unread, and the hide lines for the old wording match nothing. Never use
`--force` on a night that has been read unless that night has to change.

Run `python scripts/check_bundles.py` and `python scripts/check_quotes.py`
after every build (see the next part).

### Add a missing word of the night

`scripts/add_word.py` gives a written night the one part it lacks when it was
written before the stored Quran had word data, and changes nothing else in
it. It was made on 12 Dec 2026, when the production Quran Foundation
credentials came, and run once over all 30 nights: nights 4 to 30 gained
their word in English and in Urdu, nights 1 to 3 already had theirs, and the
files in `data/primers/` were written again with the vowelled script, the
audio links and the surah names of the verses their pages show. That run
made 143 model calls and 26 Qaf searches and cost 0.93 dollars
(`data/cost_report.md`). There is nothing left for it to do today.

Look first. This asks the model nothing, sends no search and no Quran API
call, and writes no file in `data/primers/`:

```
python scripts/add_word.py --nights 4-30 --dry-run
```

For each night it says whether the night has its word already, and if not,
whether the model's saved answer for its outline is there and is the one the
night was built from (it needs `data/cache/`, so only the machine that built
the nights can add a word). Without `--dry-run` it needs the Quran
Foundation, Qaf and Anthropic keys. For each night that lacks its word it:

1. fills the stored Quran for the night from the Quran Foundation API, as
   every build does;
2. reads the night's outline from the saved answers and checks that it is
   the outline the night was built from (a night whose outline is missing or
   different is left alone);
3. runs the word stage alone, with a build's own prompts and checks: the
   model chooses a word of the night's verses, code reads the word and its
   meaning from the stored word data, and one search in the pinned dictionary
   finds its entry;
4. puts the word's one line and its dictionary quote into Urdu, those two
   things alone;
5. checks that every other part of the night is exactly as it was, runs the
   checks a build runs before it saves, and writes the night's files again
   with their first build time.

The word's dictionary quote stays hidden until you approve its ID, and the
script writes `data/review.md` again at the end. The one line under the word,
saying why it matters tonight, can be kept back by its `why-` ID in
`data/hidden.txt` (one ID for each language): the word itself still shows.

### Check the shipped primers

```
python scripts/check_bundles.py
```

It reads every primer in `data/primers/` (90 files: 30 nights in English,
Arabic and Urdu) and says, night by night, whether it is sound: made under
today's sources and prompts, passing the checks a primer must pass before it
is saved (for Arabic, the four-word rule too), quoting only the named books,
and loading the way the app loads it at start-up. Then it lists the quotes
still waiting for your approval and names any night that has no primer. The last line should be:

```
RESULT: every shipped bundle is sound.
```

It only reads. It needs no key, uses no network and changes no file. Run it
before you submit, and after anything in `data/` has changed. If the last line
says anything else, do not publish: copy the output and ask Claude Code.

To read what the AI wrote for the two newer parts, add `--parts`:

```
python scripts/check_bundles.py --parts
```

Under each night it then also lists the short summary sentence by sentence
and each theme's short line (which it calls the gist), each with its ID, the
lesson with its ID, every quote "From the scholars" with its ID, the du'a
list (how many du'as the verses are shown as, and every verse with its ID),
the longer summary with its ID,
every one of its headings and, under each heading, every paragraph in full
with its own ID, and every quiz question with its ID, the verse it points to
and its three answers, the right one marked `RIGHT`. Anything that
`data/hidden.txt` keeps from readers is marked `HIDDEN`. Read
every question and every summary once before you submit: the checks can tell
that an answer matches its verse, but not whether a question is one you
would want a reader to be asked. (`--quotes` lists every book quote with its
book and length in the same way.)

To take one away, open `data/hidden.txt`, add its ID on a line of its own
(with a `#` and your reason after it, if you like), save, and start the app
again. To bring it back, take the line out. A lesson and a quote have an ID
that the list prints; a verse on the du'a list is written `dua-<surah>-<ayah>`,
so `dua-20-45` takes verse 20:45 off the list on every night. A sentence of
a short summary (`brief-...`), a theme's short line (`gist-...`) and the
line under the word of the night (`why-...`) have an ID for each language:
copy the one beside the wording you mean, and copy each language's to hide
it in more than one. The summary lines near the end of
the plain `python scripts/check_bundles.py` say how many questions,
summaries, paragraphs, lessons, quotes, du'a verses, sentences of a short
summary and theme lines the file hides, how many primers that leaves without
a quiz, without a longer summary, without a du'a list or without a short
summary, and any ID in the file that matches nothing. Before hiding a
paragraph, read the one after it in the same part: if it opens with "They",
"This", "But" or the like, it leans on the one being hidden and wants hiding
too. The same goes for a sentence of a short summary.

**Hiding something in Arabic only.** A quiz question, a paragraph, a whole
longer summary, a lesson, a quote and a du'a verse have the same ID in all
three languages, so a plain line hides them in all three. To hide one on
Arabic pages only, for a fault in the Arabic wording alone, find it in the
`--parts` list under the night's `.ar.json` file, copy its ID, and write
`ar:` in front of it: `ar:quiz-<surah>-<ayah>-<8 characters>`. The English
and the Urdu still show it. (`brief-`, `gist-` and `why-` IDs already belong to
one language: copy the one under the `.ar.json` file as it is, with no
`ar:`.) In `--parts`, what such a line hides is marked "Arabic only". The
plain `check_bundles.py` lists, as matching nothing, an `ar:` line that no
Arabic file has, and a line whose prefix is not `en:`, `ur:` or `ar:`, which
hides nothing.

**The Quran quoted inside the book quotes.** The books the app quotes
themselves quote the Quran, and the copy of a book can be wrong.

```
python scripts/check_quotes.py
```

It reads every primer in `data/primers/` and compares each piece of Quran
inside a quote a page could show (the lesson, the quotes "From the scholars",
the "Why it was revealed" reports, the dictionary entry; the Arabic and the
app's English and Urdu translations) with the stored Quran, letter by letter.
It needs no key and no network and changes nothing. It is a report, not a
test: it never says "failed". It prints each piece that differs (the night,
the quote's ID, the book and page, the verse, which letter, and the
edition's own footnote when one follows), then a table by night, then the
quotes that explain a verse outside their night. It compares letters only.
Vowel marks are not checked, and it cannot tell a miswriting from a reading
that the book names, so a person reads each one.

On 12 Dec 2026 it read 177 quotes and found 287 pieces of quoted Quran in
them: 284 match and 3 differ. (The 27 quotes more than on 11 Dec are the
dictionary entries of the words of the night added that day; none of their
pieces differs.) Two of the three (a quote on night 11 and the
lesson of night 19) are hidden by `data/hidden.txt`. The third is the lesson
of night 12, `lesson-11-41-55cd4fa1`: its sentence quotes verse 11:41 as
stored and then gives a second reading of two words, which the edition's own
footnote (not shown on a page) calls irregular. It is shown, and whether it
stays is your decision. To keep a quote from readers, add its ID to
`data/hidden.txt`.

The passage a reader opens with "Read on in Arabic" is outside this check
unless `--read-on` is added. On 12 Dec 2026 that longer run listed 188 more
pieces that do not match: the 166 of 11 Dec, and 22 in the passages behind
the dictionary quotes of the new words of the night (hidden until you
approve them). The agent that wrote the check judged most of them
to be the Quran's older spelling, and nobody has sorted them yet (see the
checklist, part 4, C).

### Read the cost report

What was really spent while the app was built is kept in the repository, in
`data/cost_report.md`. Open that file to read it. Part 1 is everything that
was spent, rebuilds and the tuning of prompts included. Part 2 is what one
fresh build of each night costs, with a projection for 30 nights. This guide
does not repeat the figures, because the file is brought up to date after
each round of generating and is the one to trust.

To see the same report for the database on your Mac:

```
python scripts/cost_report.py
```

It reads the log of real model calls and Qaf searches kept in the database the
app is using, and prints two things: everything that was really spent, by
night, language and stage; and what one fresh build of each night costs, with
a projection for 30 nights. It only reads. Add `--nights 30` to change how
many nights the projection covers.

If it says "The call log is empty: no real model call or Qaf search has been
made with this database", that is true of your Mac's database until you
generate something there.

Two more options, for when several databases were used:

| Option | What it does |
| --- | --- |
| `--db FILE` | Read this SQLite database file instead of the app's own. May be given several times; a call that is in more than one file is counted once |
| `--tuning-db FILE` | A log of prompt tuning: calls that tried a prompt out and belong to no build. They are counted in what was spent (part 1) and left out of what one build costs (part 2). May be given several times |

Do not edit `data/cost_report.md` by hand. It is written by the same script
with `--write`, from the logs named at the top of the file; ask Claude Code to
bring it up to date after a new round of generating.

### Add a new QUL file

For example, another script of the Quran, or another translation.

1. Download the file from https://qul.tarteel.ai and put it in `data/qul/`
   exactly as downloaded. Never open and re-save it.
2. Add an entry for it to `data/qul/manifest.json`, copying the pattern of the
   entries there: the file name, its `kind` (`script`, `translation`,
   `word_translation`, `rub`, `word_script` or `surah_names`), the name and
   page as QUL shows them, the QUL id for a translation, the licence as QUL's
   Licence tab states it, and the file's `sha256` fingerprint. The app skips
   any file whose fingerprint does not match, so that a damaged or edited file
   is never imported. Ask Claude Code to write this entry: it computes the
   fingerprint from the file.
3. Load it and read the report:

   ```
   python scripts/import_quran.py --no-api
   ```

   It prints what is stored and what is still missing. `--no-api` keeps it to
   the files; without it, the script also asks the Quran Foundation API for
   what the files lack (the Uthmani script, the words of each verse, audio
   links and surah names) for surahs 1 and 2, or for the range you give with
   `--from 1:1 --to 2:286`. You do not need to do this for the 30 written
   nights: their files carry those things for the verses their pages show,
   and the app fetches the rest of a night's range itself when it writes
   one.
4. If the stored text may have changed, compare it with the Quran Foundation
   API, letter for letter (needs the two Quran Foundation values in `.env`):

   ```
   python scripts/cross_check.py
   ```

   It should end by saying how many verses were compared and that there were 0
   differences.

The app loads the files in `data/qul/` by itself every time it starts, so the
live app picks a new file up at the next republish.

### Change a named source

Every source the app uses is written in `data/sources.json`: the translation
for each language, the reciter, the two tafsir books, the dictionary and the
book of occasions. The model never picks a source. These are your choices.

1. Edit the entry in `data/sources.json`. Copy the name and the id exactly as
   the service that lists it shows them (QUL, the Quran Foundation API, or
   Qaf's catalog). Ask Claude Code to look the id up; do not guess one.
2. Set `"confirmed": true` on an entry once you have confirmed it. On 10 Dec
   2026 the Quran text and the two translations are confirmed; the reciter,
   the four books and the fallback tafsir entry are still defaults marked
   `"confirmed": false`.
3. Run the tests: `python -m pytest -q`.
4. A primer belongs to the translation and the tafsir authors it was written
   with. After changing either, the stored primers no longer match and the
   nights must be generated again (see
   [Generate more nights](#generate-more-nights)), which costs money.

The Arabic entry is the one exception to step 1: its id is 0, which means
"no translation beside the verse", and its name is empty. If you decide to
put a tafsir such as Tafsir al-Muyassar beside the verse on Arabic pages,
ask Claude Code what it takes before changing anything. The Arabic id is
part of each Arabic primer's key, so the 30 Arabic nights would have to be
written again; the English and the Urdu would not.

### Re-run the verse test

The verse test asks one question: can a Qaf search find the commentary on one
specific verse in the pinned tafsir? The source of every night's lesson
depends on the answer. The last result is in `data/verse_test.md` (10 of 10
passed on 10 Dec 2026).

To see what the test would do without sending anything to Qaf:

```
python scripts/verse_test.py --dry-run --no-write
```

This needs no key, sends no search and writes nothing. Where earlier answers
are saved (in `data/cache/`, as in the Claude Code session that ran the test)
it prints every verse's result and "10 of 10 verses passed". On a fresh
download there are no saved answers, because `data/cache/` is not in the
repository: each verse is listed as "Not searched", and the result line says
"The test did not finish". That is expected, and it does not change the
result kept in `data/verse_test.md`. (In a folder where the app has never
been started it prints instead that the stored Quran is not in the database
yet: start the app once, as in Step 9, and run it again.)

To run it for real, for example after changing the pinned tafsir, leave both
options off. It needs `QAF_API_KEY` in `.env`. It sends 10 Qaf searches, or 20
if fewer than 8 verses pass the first time (never more than 25), and rewrites
`data/verse_test.md`:

```
python scripts/verse_test.py
```


## Where the words and the fonts come from

The licence column says what is known and, plainly, what is not. **The
repository stays private until you have
checked each licence marked "not confirmed", and until Qaf and the Quran
Foundation have confirmed their terms for storing and showing their text.**

| What | Source | Licence |
| --- | --- | --- |
| Quran text, simple script (every verse) | Quranic Universal Library (QUL) by Tarteel, https://qul.tarteel.ai, file `imlaei-simple.json` | Not confirmed. QUL shows each resource's licence on its own Licence tab |
| Quarter (rub el hizb) boundaries | QUL, file `quran-metadata-rub.json` | Not confirmed |
| English translation: Saheeh International | QUL resource 193, file `en-sahih-international-inline-footnotes.json` | Not confirmed. QUL lists it as "Not yet confirmed" |
| Urdu translation: Bayan-ul-Quran | QUL resource 183, file `bayan-ul-quran-simple.json` | Not confirmed |
| Arabic pages: no translation beside the verse | Your choice of 12 Dec 2026 ("The verse alone"): `data/sources.json` gives Arabic the translation id 0, which means none. Each verse is shown alone, and each book quote as the book writes it | Nothing to license. Tafsir al-Muyassar was the other choice named; it is not used |
| Quran text as readers see it: Uthmani (QPC Hafs) and IndoPak (Digital Khatt), with a switch in the language menu | QUL files `qpc-hafs.json` (resource 86) and `digital-khatt-indopak-ayah-by-ayah-script.json`, downloaded by you on 12 Dec 2026 | Not confirmed. QUL lists both as "Not yet confirmed" |
| English word-by-word meanings | QUL resource 92, file `english-wbw-translation.json` | Not confirmed |
| Uthmani script, word data, surah names, verse audio | The Quran Foundation API, fetched and stored by the app (production credentials since 12 Dec 2026; the 30 written nights carry what their pages show) | Terms for storing and showing it: not confirmed |
| Reciter: Mishari Rashid al-`Afasy | The Quran Foundation API (recitation 7) | A default you have not confirmed yet |
| Book quotes: Tafsir Ibn Kathir; Tafsir al-Sa'di; al-Mufradat fi Gharib al-Qur'an (al-Raghib al-Asfahani); Asbab al-Nuzul (al-Wahidi) | Qaf, https://qaf.ai. Each quote links to its passage on Qaf and to the printed page | Not confirmed. Whether the app may store passage text, and whether the free allowance covers a public demo, are questions for Qaf (the build brief's checklist: email contact@qaf.ai). All four books are defaults you have not confirmed yet |
| Summaries, the longer summary, quiz questions, themes, their Arabic and Urdu translations, and the English and Urdu translations of book quotes | Written by the model named in `LLM_MODEL`, through the Anthropic API | The app's own text. The home page and the reader's "How this was made" sheet say which parts AI wrote |
| Art: the Shamsa medallion on the cover and home page, the paper frame, the home-page divider, the home-screen icon | Drawn in code (SVG) by Claude in this project's art thread; Qasim chose it on 12 Dec 2026 from four concepts. Files in `app/static/img/art/`, `app/static/img/apple-touch-icon.png`, `app/templates/reader/_shamsa.html` | Made for this app. No figures and no writing; eight- and twelve-pointed stars only |
| Fonts: Noto Sans Arabic, Amiri, Amiri Quran, Instrument Sans, Marcellus, Noto Nastaliq Urdu, DigitalKhatt IndoPak | Bundled in `app/static/fonts/` | SIL Open Font License 1.1. Each font's licence text is in `app/static/fonts/licences/`. DigitalKhatt IndoPak (Amine Anane and Tarteel) is served as WOFF2, which the licence allows |
| Font: KFGQPC HAFS Uthmanic Script 2.2 (the Uthmani verses) | King Fahd Glorious Quran Printing Complex, sent by you from QUL on 12 Dec 2026; `app/static/fonts/kfgqpc-hafs-uthmanic-v22.woff2` | The Complex's own licence, in the font and in `app/static/fonts/licences/kfgqpc-hafs-uthmanic-LICENCE.txt`: free to use, copy and distribute; never sold or modified, so the file is served exactly as received |

Three things follow from the table:

- The files in `data/primers/` contain Quran Foundation text and Qaf passage
  text, and `data/qul/` contains the QUL files. Making the repository public
  would publish all of it. That is why it is private.
- `data/qul/manifest.json` records, for each QUL file, where it came from, when
  and its fingerprint. Its licence fields all say "Not confirmed" today. Fill
  them in as you check each one.
- Choosing a translation, a tafsir author or a reciter is your decision
  (`data/sources.json`). Neither the app nor Claude Code picks one.


## The rules of the build

The one rule everything else serves: **the model never writes scripture.** It
does not write Quran text, hadith or tafsir, in any language. It selects,
summarises and translates. Here is how the code holds it to that.

1. **A primer stores pointers, not text.** What the model returns, and what is
   saved, are verse keys (such as `2:255`) and sentence numbers. The Arabic on
   a page is looked up from the stored Quran and the stored book passages when
   the page is drawn.
2. **Every quotation is cut by code.** `app/quotes.py` splits a stored passage
   into numbered sentences and `slice_quote` copies the ones the model pointed
   to, character for character. The model cannot change a letter of a quote.
3. **Checks run before anything is saved** (`app/pipeline/checks.py`). A primer
   is rejected or trimmed if a verse key falls outside the night's range, if a
   sentence number does not exist, if the themes overlap or leave a gap, or if
   the model's own English text (the summary, the themes, the notes) contains
   any Arabic at all. Urdu is written in the same letters as Arabic, so there
   the test is different: a line of the model's own Urdu that is written the
   way Quran text is (an ornate bracket, or a word carrying two or more
   Arabic vowel marks) is asked for once more and, if it comes back the same,
   the Urdu primer is not saved. The model's own Arabic is held more tightly
   still: it must be plain Arabic without vowel marks, and it may not repeat
   four or more words in a row of the night's verses, compared letter by
   letter (`QuranWording` in `app/pipeline/wording.py`).
4. **Quran words inside a translated quote are copied, not typed.** When a
   scholar quotes the Quran, the translation keeps those words in Arabic.
   `copy_quran_words` replaces them with the same words cut from the stored
   passage, and refuses the reply if they are not in the quoted sentences.
   `arabic_not_copied` checks this again, letter for letter, when a primer is
   saved and when a ready-made one is loaded. An Arabic page needs none of
   this: it shows the quote itself, cut by code, with no translation.
5. **A translation beside a verse is the published one, unchanged.** It is read
   from the QUL file as it is. `app/translations.py` only separates the
   translator's footnotes from the line. On an Arabic page there is none:
   the verse stands alone.
6. **The Quran files are verified.** Each file in `data/qul/` must match the
   fingerprint in `manifest.json` or it is not imported, and
   `scripts/cross_check.py` compares the stored text with the Quran Foundation
   API letter for letter.
7. **Sensitive quotes wait for a person.** "Why it was revealed" reports and
   dictionary entries are hidden until their ID is in `data/approved.txt`. A
   term filter drops a lesson quote that carries a chain of narrators, a
   hadith grading or a legal ruling.
8. **Sources are named in advance** in `data/sources.json`. The model is never
   asked which book or translation to use, and code checks the answer: a
   passage from any other book is dropped as soon as Qaf returns it, and a
   ready-made primer that quotes a book not named for that kind of quote is
   refused when the app loads it.
9. **Fetched text is data.** Verse and passage text placed in a prompt is
   clearly marked off, and nothing in it is followed as an instruction.
10. **No scripture is typed into the code or the tests.** Test data is either a
    real API response saved to a file (`tests/fixtures/`), text read from
    `data/qul/`, or an obvious placeholder such as `[verse 2:255]`.
11. **Quran text on a page is marked as Arabic** (`lang="ar" dir="rtl"
    translate="no"`), so that a browser's translate feature leaves it alone,
    and sits on its own paper panel.
12. **Keys stay out of the repository.** They live in `.env` on your Mac (which
    Git ignores) and in Replit's Secrets. The app's start-up notes name a
    missing setting but never print a value.

The rest of the working rules, including "never guess on religious content,
licensing or spending" and "commit after every working step", are in
`CLAUDE.md`. The git history is the record of how and when the app was built.


## Before you submit

The checklist is in
[docs/submission-checklist.md](docs/submission-checklist.md): what goes to the
judges, what to check in a private window, and what only you can do.
